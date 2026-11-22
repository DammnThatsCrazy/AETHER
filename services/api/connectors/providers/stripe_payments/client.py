"""Stripe API access shared by the Stripe charges adapters.

The credential is a Stripe secret key (``sk_``) or restricted key (``rk_``),
read defensively from a plain dict or a structured credential. The key prefix
decides the source realm (``_test_`` keys read test-mode data, ``_live_`` keys
live data), so a sandbox key can never write into the live object namespace.

Every request goes to the fixed host ``api.stripe.com`` with a version pinned in
code; no tenant value reaches a URL host. No secret material is placed in an
error code or result ``detail``.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Optional

from shared.credentials.types import to_plaintext_dict
from shared.integration_contracts.acquisition import AcquisitionContext
from shared.integration_contracts.results import AdapterResult, AdapterStatus, RateLimitInfo

STRIPE_API_BASE = "https://api.stripe.com/v1"
STRIPE_API_VERSION = "2026-03-25.dahlia"
_REQUEST_TIMEOUT_SECONDS = 15.0
_KEY_RE = re.compile(r"^(sk|rk)_(test|live)_[A-Za-z0-9]{16,}$")
_ACCOUNT_RE = re.compile(r"^acct_[A-Za-z0-9]{8,}$")


class StripeFailure(Exception):
    """A classified Stripe call failure with a safe code."""

    def __init__(
        self, status: AdapterStatus, code: str, *, retry_after_ms: Optional[float] = None
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.retry_after_ms = retry_after_ms

    def result(self, latency_ms: Optional[float] = None) -> AdapterResult[Any]:
        return AdapterResult(
            success=False,
            status=self.status,
            error_code=self.code,
            retryable=self.status in (AdapterStatus.RETRYABLE_ERROR, AdapterStatus.RATE_LIMITED),
            latency_ms=latency_ms,
            rate_limit=RateLimitInfo(retry_after_ms=self.retry_after_ms)
            if self.retry_after_ms is not None
            else None,
            data={"detail": self.code.replace("_", " ")},
        )


def api_key(context: AcquisitionContext) -> str:
    cred = context.credential
    if cred is None:
        return ""
    if isinstance(cred, dict):
        plain = dict(cred)
    else:
        try:
            plain = to_plaintext_dict(cred)  # type: ignore[arg-type]
        except Exception:  # pragma: no cover - unknown credential object
            plain = {}
    return str(plain.get("api_key") or plain.get("secret_key") or "").strip()


def key_realm(key: str) -> Optional[str]:
    """``test`` or ``live`` from a well-formed key; ``None`` when malformed."""
    match = _KEY_RE.fullmatch(key or "")
    return match.group(2) if match else None


def configured_account_id(context: AcquisitionContext) -> Optional[str]:
    value = str(context.config.get("stripe_account_id") or "").strip()
    return value if _ACCOUNT_RE.fullmatch(value) else None


def valid_account_id(value: object) -> bool:
    return isinstance(value, str) and bool(_ACCOUNT_RE.fullmatch(value))


def http_client():
    """Lazy httpx client factory; tests patch this seam."""
    import httpx

    return httpx.AsyncClient(timeout=_REQUEST_TIMEOUT_SECONDS)


def _retry_after_ms(headers: Mapping[str, str]) -> float:
    try:
        return float(headers.get("Retry-After") or 1) * 1000.0
    except (TypeError, ValueError):
        return 1000.0


async def get(
    client: Any,
    key: str,
    path: str,
    params: Optional[Any] = None,
    *,
    account: Optional[str] = None,
) -> dict[str, Any]:
    """GET ``/v1/{path}``; returns the JSON object or raises :class:`StripeFailure`."""
    headers = {"Stripe-Version": STRIPE_API_VERSION, "Accept": "application/json"}
    if account:
        headers["Stripe-Account"] = account
    try:
        response = await client.get(
            f"{STRIPE_API_BASE}/{path}", params=params, headers=headers, auth=(key, "")
        )
    except Exception as exc:  # noqa: BLE001 - exception text may carry request data
        raise StripeFailure(AdapterStatus.RETRYABLE_ERROR, "connection_failed") from exc
    status = response.status_code
    if status == 401:
        raise StripeFailure(AdapterStatus.UNAUTHORIZED, "unauthorized")
    if status == 403:
        raise StripeFailure(AdapterStatus.UNAUTHORIZED, "permission_denied")
    if status == 429:
        raise StripeFailure(
            AdapterStatus.RATE_LIMITED, "rate_limited", retry_after_ms=_retry_after_ms(response.headers)
        )
    if 500 <= status < 600:
        raise StripeFailure(AdapterStatus.RETRYABLE_ERROR, f"http_{status}")
    if status != 200:
        raise StripeFailure(AdapterStatus.PERMANENT_ERROR, f"http_{status}")
    try:
        body = response.json()
    except Exception as exc:  # noqa: BLE001
        raise StripeFailure(AdapterStatus.RETRYABLE_ERROR, "invalid_json") from exc
    if not isinstance(body, dict):
        raise StripeFailure(AdapterStatus.RETRYABLE_ERROR, "invalid_json")
    return body


async def resolve_account(client: Any, key: str, configured: Optional[str]) -> str:
    """The Stripe account the key belongs to.

    Reads ``/v1/account`` when the key may. A restricted key often may not; then
    the tenant-supplied ``stripe_account_id`` is confirmed by addressing it in
    ``Stripe-Account``: Stripe answers only for the key's own account (any other
    account is refused to a non-Connect key), so the id is verified, not trusted.
    """
    try:
        body = await get(client, key, "account")
        account_id = body.get("id")
        if valid_account_id(account_id):
            if configured and configured != account_id:
                raise StripeFailure(AdapterStatus.PERMANENT_ERROR, "stripe_account_mismatch")
            return str(account_id)
        raise StripeFailure(AdapterStatus.RETRYABLE_ERROR, "account_identity_missing")
    except StripeFailure as exc:
        if exc.code != "permission_denied":
            raise
    if not configured:
        raise StripeFailure(AdapterStatus.PERMANENT_ERROR, "stripe_account_id_required")
    try:
        await get(client, key, "balance", account=configured)
    except StripeFailure as exc:
        if exc.code == "permission_denied":
            raise StripeFailure(AdapterStatus.PERMANENT_ERROR, "stripe_account_mismatch") from None
        raise
    return configured


__all__ = [
    "STRIPE_API_BASE",
    "STRIPE_API_VERSION",
    "StripeFailure",
    "api_key",
    "configured_account_id",
    "get",
    "http_client",
    "key_realm",
    "resolve_account",
    "valid_account_id",
]
