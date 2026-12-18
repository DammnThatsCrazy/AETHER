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
never stored, only whether one was present.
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
    requirement = chosen if isinstance(chosen, Mapping) else (accepts[0] if accepts else {})
    inner = (signature or {}).get("payload") or {}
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
