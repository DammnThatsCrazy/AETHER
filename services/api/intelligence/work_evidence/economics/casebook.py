"""Two worked cases a reader can replay by adding and removing evidence.

Both are fictional and fixed. ``shared_wallet_case`` asks who spent 0.08 USDC
from an account two agents share. ``cross_chain_case`` asks whether a merchant
was paid after a deposit on another network. Each conclusion stands alone, so
one missing record leaves only its own answer unknown.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

SPENT, RETURNED = 80_000, 30_000  # USDC atomic units, six decimals

# toggle → label, on by default
TOGGLES: dict[str, tuple[str, bool]] = {
    "bind": ("The provider binds run R17 to agent A", True),
    "sign": ("The signer links R17 to intent I8", True),
    "allow": ("A verified grant and its revocation history", True),
    "late": ("The action came after the revocation", False),
    "final": ("A final transfer linked to I8", True),
    "duplicate": ("The receipt L4 arrives a second time", True),
    "refund": ("A final linked refund of 0.03 USDC", True),
    "delivery": ("The merchant and the client both confirm delivery", True),
    "conflict": ("The network or asset does not match the intent", False),
}

# status → merchant payment, what was found, what to do next
_ROUTE: dict[str, tuple[str, str, str, str]] = {
    "PROCESSING": (
        "pending", "Payment on Base is pending.",
        "The route has not reached a final outcome. Record the deposit and wait for evidence from the destination.",
        "Keep retries on the same operation. A new deposit could pay twice."),
    "SUCCESS": (
        "delivered", "The merchant received 1.000 USDC on Base.",
        "The facilitator reports that the merchant was paid. This is one purchase. "
        "Confirm it on the destination network when that evidence is available.",
        "Check the service receipt. Unused buffer that went back to the buyer is not a merchant refund."),
    "REFUNDED": (
        "refunded", "No payment on Base.",
        "The route reports a return to the refund address, less any refund fee.",
        "Check the return on the origin network. The refund address does not identify the payer."),
    "FAILED": (
        "failed", "No payment on Base.",
        "The route failed. It completed neither a payment nor an automatic refund.",
        "Mark the money as outstanding for review, and look for separate evidence that it was recovered."),
    "KYT_BLOCKED": (
        "held", "No payment on Base.",
        "The route reports funds held for a compliance review. No automatic refund is established.",
        "Pass it to authorized compliance staff. Keep the hold on record, and do not call the funds returned."),
}


def _said(state: str, text: str) -> dict[str, str]:
    return {"state": state, "text": text}


def shared_wallet_case(evidence: Mapping[str, bool]) -> dict[str, Any]:
    """Replay "Who spent the 0.08 USDC?". An omitted toggle is evidence nobody has."""
    if unknown := sorted(set(evidence) - set(TOGGLES)):
        raise ValueError(f"unknown evidence: {', '.join(unknown)}")
    has = {name: bool(evidence.get(name, False)) for name in TOGGLES}
    matched = has["bind"] and has["sign"]
    usable = has["final"] and not has["conflict"]
    # Keyed by receipt, so a repeat of L4 changes nothing.
    receipts: dict[str, int] = {}
    if usable:
        for name, units in [("L4", SPENT), *([("L4", SPENT)] if has["duplicate"] else []),
                            *([("F5", -RETURNED)] if has["refund"] else [])]:
            receipts[name] = units

    identity = (_said("corroborated", "Agent A. The run and the signer match.") if matched
                else _said("unknown", "Unknown. The shared account alone does not show who acted."))
    authority = (_said("unknown", "Not known. The evidence is incomplete.") if not matched or not has["allow"]
                 else _said("review", "Review. The action came after the revocation.") if has["late"]
                 else _said("in_scope", "In scope. The action came before the revocation."))
    execution = (_said("observed", "The signer recorded run R17 acting on intent I8.") if has["sign"]
                 else _said("unknown", "The SDK reports success. That shows a request, not an execution."))
    settlement = (_said("disputed", "Disputed. Hold it until the records agree.") if has["conflict"]
                  else _said("unknown", "Not confirmed. Leave it out of the totals.") if not usable
                  else _said("final", "0.08 USDC paid, 0.03 returned, 0.05 net." if has["refund"]
                             else "0.08 USDC paid. No refund is shown."))
    delivery = (_said("corroborated", "Confirmed separately by both sides.") if has["delivery"]
                else _said("unknown", "Unknown. Check the service deadline and whether the feed is healthy."))
    decision = ("No net value is assigned to this operation." if not usable
                else "Record the account's spend and name no agent." if not matched
                else "Record the expense, with authority unknown." if not has["allow"]
                else "Record the expense and review the grant mismatch." if has["late"]
                else "Assign this expense to run R17. Agent B receives no expense.")
    amount: Optional[dict[str, Any]] = {
        "gross": str(receipts["L4"]), "refund": str(-receipts.get("F5", 0)), "net": str(sum(receipts.values())),
        "asset": "USDC", "decimals": 6, "receipts": sorted(receipts),
    } if usable else None
    return {"evidence": has, "identity": identity, "authority": authority, "execution": execution,
            "settlement": settlement, "delivery": delivery, "amount": amount, "decision": decision}


def cross_chain_case(status: str) -> dict[str, Any]:
    """Replay "Did the merchant get paid?" for one route status, after the deposit is final."""
    if status not in _ROUTE:
        raise ValueError(f"unknown route status: use one of {', '.join(_ROUTE)}")
    state, payout, finding, follow_up = _ROUTE[status]
    paid = status == "SUCCESS"
    return {
        "status": status, "state": state, "payout": payout, "finding": finding, "follow_up": follow_up,
        "merchant_paid": True if paid else None if status == "PROCESSING" else False,
        "deposit": {"network": "Arbitrum", "asset": "USDC", "decimals": 6, "amount": "1005000"},
        "paid_out": {"network": "Base", "asset": "USDC", "decimals": 6, "amount": "1000000"} if paid else None,
        "deposit_is_not_payment": True,
    }


def cases() -> dict[str, Any]:
    """What the page needs to draw both cases."""
    return {
        "shared_wallet": {
            "title": "Who spent the 0.08 USDC?", "basis": "synthetic",
            "text": "Agents A and B share one account. Choose which evidence the reviewer can see. "
                    "The SDK always reports success.",
            "toggles": [{"id": name, "label": label, "default": on} for name, (label, on) in TOGGLES.items()],
        },
        "cross_chain": {
            "title": "Did the merchant get paid?", "basis": "synthetic",
            "text": "A buyer deposits 1.005 USDC on Arbitrum. The merchant is owed 1.000 USDC on Base. "
                    "Choose what the route reports.",
            "statuses": list(_ROUTE), "default": "PROCESSING",
        },
    }


__all__ = ["TOGGLES", "cases", "cross_chain_case", "shared_wallet_case"]
