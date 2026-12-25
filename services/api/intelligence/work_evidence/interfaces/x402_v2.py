"""x402 V2 payment headers (and legacy V1) → a payment observation and a cost claim.

Observation only (ADR-012): Aether never issues the requirement, signs, or
settles. V2 headers carry base64-encoded JSON:

* ``PAYMENT-REQUIRED`` — the server's requirements (``x402Version``, ``accepts``);
* ``PAYMENT-SIGNATURE`` — the client's signed payment payload;
* ``PAYMENT-RESPONSE`` — the server's settlement result (``success``, ``transaction``).

Legacy ``X-PAYMENT`` / ``X-PAYMENT-RESPONSE`` (base64 or plain JSON) are read the
same way. The result is a ``settlement`` cost graded ``claimed`` until the
transaction is checked on-chain, or ``provider_reported`` when the server's
response reports success; a failed settlement is ``failed``. Signatures are
never stored, only whether one was present. NEAR Intents routes report each
leg separately and produce no cost from headers alone.
"""
from __future__ import annotations

import base64
import binascii
import json
from typing import Any, Mapping, Optional

MAX_HEADER = 16_384
V2 = {"required": "payment-required", "signature": "payment-signature", "response": "payment-response"}
LEGACY = {"signature": "x-payment", "response": "x-payment-response"}


def _decode(value: Optional[str]) -> Optional[dict[str, Any]]:
    if not value:
        return None
    if len(value) > MAX_HEADER:
        raise ValueError("header value too large")
    text = value.strip()
    if not text.startswith("{"):
        try:
            text = base64.b64decode(text + "=" * (-len(text) % 4), validate=False).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as exc:
            raise ValueError("header is neither JSON nor base64 JSON") from exc
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("header JSON must be an object")
    return data


def _headers(payload: Mapping[str, Any]) -> dict[str, str]:
    raw = payload.get("headers") if isinstance(payload.get("headers"), Mapping) else payload
    return {str(k).lower(): str(v) for k, v in raw.items() if isinstance(v, str)}


def _field(record: Mapping[str, Any], key: str) -> str | None:
    value = record.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid {key}")
    return value


def _atomic(record: Mapping[str, Any], key: str) -> str | None:
    value = record.get(key)
    if value is not None and not (isinstance(value, str) and value.isascii() and value.isdecimal()):
        raise ValueError("invalid atomic amount")
    return value


def _near_state(response: Mapping[str, Any], reported: Mapping[str, Any], *,
                selected: bool, quoted: bool, conflicting: bool, complete: bool) -> str:
    if conflicting:
        return "conflicting"
    if not selected:
        if response:
            return "unknown"
        return "quoted" if quoted else "offered"
    reason = response.get("errorReason")
    status = _field(reported, "status")
    if response.get("success") is True:
        if reason or status not in (None, "SUCCESS"):
            return "conflicting"
        return "delivery_reported" if quoted and complete else "unknown"
    if not response or reason == "requirements_unresolved":
        return "quoted" if quoted else "offered"
    if reason == "settlement_pending":
        if status not in (None, "KNOWN_DEPOSIT_TX", "PENDING_DEPOSIT", "PROCESSING", "INCOMPLETE_DEPOSIT"):
            return "conflicting"
        return "pending"
    if reason == "duplicate_settlement":
        return "duplicate"
    if reason == "invalid_exact_near_intents_quote_mismatch":
        return "conflicting"
    if reason == "invalid_exact_near_intents_payment_failed":
        return {"REFUNDED": "refund_reported", "FAILED": "failed", "KYT_BLOCKED": "held"}.get(status, "unknown")
    return "unknown"


def _near_intents(requirement: Mapping[str, Any], extra: Mapping[str, Any], inner: Mapping[str, Any],
                  response: Mapping[str, Any], *, selected: bool) -> dict[str, Any]:
    """x402 exact, upfront, transaction-proof in instrument mode (x402 PR 3370).

    Header claims cannot certify either transfer. Never turn a deposit address
    into a merchant, a quote into a cost, or a delivery claim into fulfillment.
    Allowlist returned fields: credentials, memos and raw headers stay out.
    """
    if (requirement.get("scheme"), extra.get("paymentFlow"), extra.get("assetTransferMethod"),
            extra.get("bindingMode")) != ("exact", "upfront", "transaction-proof", "instrument"):
        raise ValueError("unsupported near-intents binding")
    dest = extra.get("destination")
    reported = response.get("extra", {})
    if not isinstance(dest, Mapping) or not isinstance(reported, Mapping):
        raise ValueError("invalid near-intents destination or response")
    origin = _field(requirement, "network")
    asset = _field(requirement, "asset")
    amount = _atomic(requirement, "amount")
    deposit = _field(requirement, "payTo")
    if deposit == "x402:unresolved":
        deposit = None
    target = {
        "network": _field(dest, "network"), "asset": _field(dest, "asset"),
        "recipient": _field(dest, "recipient"), "amount_atomic": _atomic(dest, "amount"),
    }
    if not all((origin, asset, amount, *target.values())):
        raise ValueError("missing near-intents terms")

    # Compare only the transaction presented on this attempt. A replacement
    # transaction on a later retry does not define a new purchase.
    presented = _field(inner, "transactionId")
    reported_tx = _field(response, "transaction")
    checks = (
        (_field(response, "network"), origin),
        (_atomic(response, "amount"), amount),
        (reported_tx, presented),
        (_field(reported, "destinationNetwork"), target["network"]),
        (_atomic(reported, "destinationAmount"), target["amount_atomic"]),
    )
    state = _near_state(
        response, reported, selected=selected,
        quoted=bool(deposit and _field(extra, "operationToken")),
        conflicting=any(actual and expected and actual != expected for actual, expected in checks),
        complete=all(actual and expected for actual, expected in checks) and bool(_field(response, "payer")),
    )
    return {
        "grade": "observed" if response else "declared",
        "cost": None,
        "payment": {
            "x402_version": 2, "scheme": "exact", "network": origin, "asset": asset,
            "payer": _field(response, "payer"), "amount_atomic": amount, "pay_to": None,
            "transaction": presented or reported_tx, "settled": False, "resource": None,
            "signature_present": bool(inner.get("signature")), "error_reason": _field(response, "errorReason"),
            "route": {
                "method": "near-intents", "state": state, "deposit_address": deposit,
                "destination": {**target, "transaction": _field(reported, "destinationTxHash")},
            },
        },
    }


def map_headers(payload: Mapping[str, Any], *, include_content: bool = False) -> dict[str, Any]:
    h = _headers(payload)
    required = _decode(h.get(V2["required"]))
    signature = _decode(h.get(V2["signature"]))
    response = _decode(h.get(V2["response"]))
    version = 2
    if signature is None and response is None and required is None:
        signature, response, version = _decode(h.get(LEGACY["signature"])), _decode(h.get(LEGACY["response"])), 1
    if signature is None and response is None and required is None:
        raise ValueError("no x402 headers")
    version = int((signature or required or {}).get("x402Version") or version)

    # V2 echoes the requirement the client chose as ``accepted``; else the first offered.
    accepts = [a for a in (required or {}).get("accepts") or [] if isinstance(a, Mapping)]
    chosen = (signature or {}).get("accepted")
    receipt_details = (response or {}).get("extra")
    routed_receipt = isinstance(receipt_details, Mapping) and (
        "destinationNetwork" in receipt_details or "destinationAmount" in receipt_details
    )
    mixed_routes = len(accepts) > 1 and any(
        isinstance(a.get("extra"), Mapping) and a["extra"].get("assetDeliveryMethod") == "near-intents"
        for a in accepts
    )
    if version == 2 and not isinstance(chosen, Mapping) and (mixed_routes or (routed_receipt and not accepts)):
        # The first offer is not evidence of which route a payer chose.
        return {"payment": {"x402_version": 2, "scheme": None, "network": None, "asset": None,
                            "payer": None, "pay_to": None, "amount_atomic": None, "transaction": None,
                            "resource": None, "signature_present": False, "settled": False,
                            "error_reason": None, "route": {"state": "unselected"}},
                "cost": None, "grade": "observed" if response else "declared"}
    requirement = chosen if isinstance(chosen, Mapping) else (accepts[0] if accepts else {})
    inner = (signature or {}).get("payload") or {}
    extra = requirement.get("extra")
    if version == 2 and isinstance(extra, Mapping) and extra.get("assetDeliveryMethod") == "near-intents":
        if not isinstance(inner, Mapping):
            raise ValueError("invalid near-intents payload")
        return _near_intents(requirement, extra, inner, response or {}, selected=isinstance(chosen, Mapping))
    authorization = inner.get("authorization") if isinstance(inner, Mapping) else None
    authorization = authorization if isinstance(authorization, Mapping) else {}
    network = (response or {}).get("network") or (signature or {}).get("network") or requirement.get("network")
    payer = (response or {}).get("payer") or authorization.get("from") or (signature or {}).get("payer")
    pay_to = authorization.get("to") or requirement.get("payTo")
    value = authorization.get("value") or requirement.get("amount") or requirement.get("maxAmountRequired")
    transaction = (response or {}).get("transaction") or (signature or {}).get("tx_hash")

    if response is None:
        verification = "claimed"
    elif response.get("success") is True or response.get("verified") is True:
        verification = "provider_reported"
    else:
        verification = "failed"
    observation = {
        "x402_version": version,
        "scheme": (signature or {}).get("scheme") or requirement.get("scheme"),
        "network": network,
        "resource": requirement.get("resource"),
        "asset": requirement.get("asset"),
        "pay_to": pay_to,
        "payer": payer,
        "amount_atomic": str(value) if value is not None else None,
        "transaction": transaction,
        "signature_present": bool(isinstance(inner, Mapping) and inner.get("signature")),
        "settled": verification == "provider_reported",
        "error_reason": (response or {}).get("errorReason"),
    }
    cost = None
    if value is not None:
        cost = {"kind": "settlement", "asset": requirement.get("asset"), "amount_atomic": str(value),
                "network": network, "transaction": transaction, "verification": verification}
    return {"payment": observation, "cost": cost, "grade": "observed" if response else "declared"}


__all__ = ["map_headers"]
