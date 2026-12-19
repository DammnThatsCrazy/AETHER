"""Audience-bound, per-call origin receipts.

Aether mints one receipt for each call it accepts. A receipt names the tenant
(bound into the MAC, never carried in clear), the destination audience, the
request, the optional task reference, a keyed fingerprint of the principal the
server authenticated, and a short expiry. An application entry record that
presents a valid receipt proves which call it was; its caller is confirmed only
when it matches the bound principal. A receipt presented on a different
request is a replay and stays ``conflicting``.

Format: ``aor1.<b64url(json payload)>.<b64url(mac)>``. The MAC is
HMAC-SHA256 under the correlation keyring (``AGENT_CORRELATION_TOKEN_KEYS``:
the first key signs, every key verifies) with its own domain string, so a
receipt can never be confused with a correlation token.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from shared.common.common import utc_now
from shared.temporal.instant import ensure_aware_utc

RECEIPT_PREFIX = "aor1"
RECEIPT_HEADER = "X-Aether-Origin-Receipt"
RECEIPT_INDEX_KIND = "origin_receipt"
DEFAULT_RECEIPT_TTL = timedelta(seconds=300)
MAX_RECEIPT_TTL = timedelta(seconds=900)
MAX_RECEIPT_LENGTH = 1024
ACCESS_AUDIENCE = "aether-api"

_DOMAIN = b"aether-origin-receipt:v1\x00"
_B64 = re.compile(r"^[A-Za-z0-9_-]+$")
_TASK_REF = re.compile(r"^ctk_[A-Za-z0-9_-]{16,64}$")


@dataclass(frozen=True)
class IssuedReceipt:
    token: str
    receipt_id: str
    expires_at: datetime


@dataclass(frozen=True)
class ReceiptCheck:
    valid: bool
    reason: Optional[str] = None  # signature | tenant | audience | expired | malformed
    receipt_id: Optional[str] = None
    request_id: Optional[str] = None
    task_ref: Optional[str] = None
    key_id: Optional[str] = None
    principal_fp: Optional[str] = None


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    if not _B64.fullmatch(text):
        raise ValueError("not base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _mac(secret: bytes, tenant_id: str, payload_b64: str) -> str:
    tenant = hashlib.sha256(tenant_id.encode("utf-8")).digest()
    return _b64e(hmac.new(bytes(secret), _DOMAIN + tenant + payload_b64.encode("ascii"), hashlib.sha256).digest())


def _tenant_fingerprint(secret: bytes, tenant_id: str) -> str:
    """A keyed, non-reversible tenant tag: tells "other tenant" from "forged"."""
    return _b64e(hmac.new(bytes(secret), _DOMAIN + b"tenant\x00" + tenant_id.encode("utf-8"),
                          hashlib.sha256).digest()[:9])


def _principal_fingerprint(secret: bytes, tenant_id: str, principal: str) -> str:
    """A keyed, non-reversible tag of the authenticated principal.

    The payload is readable by whoever holds the receipt, so the principal is
    never carried in clear; only someone presenting the same principal string
    can be matched against it.
    """
    message = _DOMAIN + b"principal\x00" + tenant_id.encode("utf-8") + b"\x00" + principal.encode("utf-8")
    return _b64e(hmac.new(bytes(secret), message, hashlib.sha256).digest()[:18])


def principal_matches(keyring, check: "ReceiptCheck", tenant_id: str, principal: Optional[str]) -> bool:
    """``True`` only when ``principal`` is the one the receipt was minted for."""
    if keyring is None or not principal or not check.principal_fp or not check.key_id:
        return False
    secret = keyring.keys.get(check.key_id)
    if secret is None:
        return False
    return hmac.compare_digest(_principal_fingerprint(secret, tenant_id, principal), check.principal_fp)


def receipt_keyring():
    """The configured correlation keyring, or ``None`` (no receipts minted)."""
    from actions.agent_correlation.keys import configured_keyring

    return configured_keyring()


def mint_receipt(
    keyring,
    *,
    tenant_id: str,
    audience: str,
    request_id: str,
    task_ref: Optional[str] = None,
    principal: Optional[str] = None,
    ttl: timedelta = DEFAULT_RECEIPT_TTL,
    now: Optional[datetime] = None,
) -> IssuedReceipt:
    if not tenant_id or not audience or not request_id:
        raise ValueError("tenant_id, audience and request_id are required")
    if ttl <= timedelta(0) or ttl > MAX_RECEIPT_TTL:
        raise ValueError(f"ttl must be positive and at most {MAX_RECEIPT_TTL}")
    if task_ref is not None and not _TASK_REF.fullmatch(task_ref):
        task_ref = None
    issued = ensure_aware_utc(now or utc_now()).replace(microsecond=0)
    expires = issued + ttl
    receipt_id = "orc_" + secrets.token_urlsafe(20)[:26]
    secret = keyring.secret(keyring.signing_key_id)
    payload = {"aud": audience[:128], "tfp": _tenant_fingerprint(secret, tenant_id), "exp": int(expires.timestamp()), "iat": int(issued.timestamp()),
               "kid": keyring.signing_key_id, "req": request_id[:128], "rid": receipt_id, "task": task_ref,
               "prn": _principal_fingerprint(secret, tenant_id, principal) if principal else None}
    payload_b64 = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    token = f"{RECEIPT_PREFIX}.{payload_b64}.{_mac(secret, tenant_id, payload_b64)}"
    return IssuedReceipt(token=token, receipt_id=receipt_id, expires_at=expires)


def _malformed() -> ReceiptCheck:
    return ReceiptCheck(valid=False, reason="malformed")


def verify_receipt(keyring, token: str, *, tenant_id: str, audience: str,
                   now: Optional[datetime] = None) -> ReceiptCheck:
    if not isinstance(token, str) or not token or len(token) > MAX_RECEIPT_LENGTH or keyring is None:
        return _malformed()
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != RECEIPT_PREFIX:
        return _malformed()
    _prefix, payload_b64, mac = parts
    try:
        payload: dict[str, Any] = json.loads(_b64d(payload_b64))
    except (ValueError, binascii.Error, UnicodeDecodeError):
        return _malformed()
    if not isinstance(payload, dict) or not isinstance(payload.get("kid"), str):
        return _malformed()
    secret = keyring.keys.get(payload["kid"])
    if secret is None:
        return ReceiptCheck(valid=False, reason="signature")
    ids = {"receipt_id": payload.get("rid"), "request_id": payload.get("req"), "task_ref": payload.get("task"),
           "key_id": payload["kid"], "principal_fp": payload.get("prn") if isinstance(payload.get("prn"), str) else None}
    if not hmac.compare_digest(_mac(secret, tenant_id, payload_b64), mac):
        other_tenant = payload.get("tfp") != _tenant_fingerprint(secret, tenant_id)
        return ReceiptCheck(valid=False, reason="tenant" if other_tenant else "signature")
    if payload.get("aud") != audience:
        return ReceiptCheck(valid=False, reason="audience", **ids)
    current = ensure_aware_utc(now or utc_now())
    try:
        expires = datetime.fromtimestamp(int(payload["exp"]), tz=timezone.utc)
    except (KeyError, TypeError, ValueError, OverflowError):
        return _malformed()
    if current >= expires:
        return ReceiptCheck(valid=False, reason="expired", **ids)
    return ReceiptCheck(valid=True, **ids)


async def record_receipt_use(keys_repo, tenant_id: str, receipt_id: str, observation_id: str,
                             request_id: str) -> bool:
    """Record that ``request_id`` presented ``receipt_id``; ``False`` on replay."""
    marker = f"req:{request_id}"
    await keys_repo.index(tenant_id, marker, [(RECEIPT_INDEX_KIND, receipt_id)])
    users = await keys_repo.observations_for(tenant_id, RECEIPT_INDEX_KIND, receipt_id)
    return all(user == marker for user in users)


async def mint_for_access_call(tenant_id: str, request_id: str, task_ref_header: Optional[str],
                               principal: Optional[str] = None) -> Optional[IssuedReceipt]:
    keyring = receipt_keyring()
    if keyring is None:
        return None
    return mint_receipt(keyring, tenant_id=tenant_id, audience=ACCESS_AUDIENCE, request_id=request_id,
                        task_ref=task_ref_header if task_ref_header and _TASK_REF.fullmatch(task_ref_header) else None,
                        principal=principal)


__all__ = [
    "ACCESS_AUDIENCE", "IssuedReceipt", "RECEIPT_HEADER", "ReceiptCheck", "mint_for_access_call",
    "mint_receipt", "principal_matches", "record_receipt_use", "receipt_keyring", "verify_receipt",
]
