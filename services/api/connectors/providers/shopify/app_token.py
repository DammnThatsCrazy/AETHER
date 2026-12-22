"""Shopify Admin API tokens for the ``graphql_app`` credential profile.

The ``graphql`` profile carries a long-lived ``shop_access_token``. The
``graphql_app`` profile carries the app's ``client_id`` and ``client_secret``
instead and mints a short-lived Admin API token per shop with Shopify's
client-credentials grant (``POST https://{shop}/admin/oauth/access_token``).
Those tokens expire after about a day, so the durable credential is the client
pair and every adapter call resolves a current token through
:func:`resolve_admin_token`.

Minted tokens are cached in process memory only, keyed by shop and a digest of
the client pair, and dropped a minute before expiry. They are never persisted,
logged, or included in a result ``detail``. The shop host must already be the
validated ``*.myshopify.com`` host (the SSRF choke point in ``auth``).
"""

from __future__ import annotations

import hashlib
import time
from typing import Any, Optional

from shared.integration_contracts.results import AdapterStatus

GRAPHQL_TOKEN_MODE = "graphql"
GRAPHQL_APP_MODE = "graphql_app"
GRAPHQL_MODES = frozenset({GRAPHQL_TOKEN_MODE, GRAPHQL_APP_MODE})
# Each GraphQL credential profile activates its own orders stream.
GRAPHQL_STREAM_BY_MODE = {GRAPHQL_TOKEN_MODE: "orders", GRAPHQL_APP_MODE: "orders_app"}

_EXPIRY_MARGIN_SECONDS = 60.0
_DEFAULT_LIFETIME_SECONDS = 3600.0
_cache: dict[tuple[str, str], tuple[str, float]] = {}


class AdminTokenUnavailable(Exception):
    """A token could not be resolved; carries a safe status and code only."""

    def __init__(self, status: AdapterStatus, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def is_graphql_mode(mode: object) -> bool:
    return str(mode or "").strip().lower() in GRAPHQL_MODES


def orders_api_mode(config: Optional[dict[str, Any]]) -> str:
    return str((config or {}).get("orders_api") or "rest").strip().lower()


def credential_present(mode: str, cred: dict[str, Any]) -> bool:
    """Whether the credential carries what ``mode`` authenticates with."""
    if mode == GRAPHQL_APP_MODE:
        return bool(str(cred.get("client_id") or "").strip()) and bool(
            str(cred.get("client_secret") or "").strip()
        )
    return bool(str(cred.get("shop_access_token") or "").strip())


def _cache_key(shop_domain: str, client_id: str, client_secret: str) -> tuple[str, str]:
    digest = hashlib.sha256(f"{client_id}\x00{client_secret}".encode()).hexdigest()
    return shop_domain, digest


def clear_cache() -> None:
    _cache.clear()


async def resolve_admin_token(
    client: Any, mode: str, shop_domain: str, cred: dict[str, Any]
) -> str:
    """Return a current Admin API token for ``shop_domain``.

    ``graphql`` returns the stored token. ``graphql_app`` returns a cached
    unexpired token or mints one. Raises :class:`AdminTokenUnavailable`.
    """
    if mode != GRAPHQL_APP_MODE:
        token = str(cred.get("shop_access_token") or "").strip()
        if not token:
            raise AdminTokenUnavailable(AdapterStatus.PERMANENT_ERROR, "shop_access_token_missing")
        return token
    client_id = str(cred.get("client_id") or "").strip()
    client_secret = str(cred.get("client_secret") or "").strip()
    if not client_id or not client_secret:
        raise AdminTokenUnavailable(AdapterStatus.PERMANENT_ERROR, "client_credentials_missing")
    key = _cache_key(shop_domain, client_id, client_secret)
    cached = _cache.get(key)
    now = time.monotonic()
    if cached is not None and cached[1] > now:
        return cached[0]
    try:
        response = await client.post(
            f"https://{shop_domain}/admin/oauth/access_token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Accept": "application/json"},
        )
    except Exception as exc:  # noqa: BLE001 - exception text may echo the request
        raise AdminTokenUnavailable(AdapterStatus.RETRYABLE_ERROR, "connection_failed") from exc
    if response.status_code == 429:
        raise AdminTokenUnavailable(AdapterStatus.RATE_LIMITED, "rate_limited")
    if 500 <= response.status_code < 600:
        raise AdminTokenUnavailable(AdapterStatus.RETRYABLE_ERROR, f"http_{response.status_code}")
    if response.status_code in (400, 401, 403):
        # Shopify answers an unknown client or a wrong secret with 400.
        raise AdminTokenUnavailable(AdapterStatus.UNAUTHORIZED, "client_credentials_rejected")
    if response.status_code != 200:
        raise AdminTokenUnavailable(AdapterStatus.PERMANENT_ERROR, f"http_{response.status_code}")
    try:
        body = response.json()
    except Exception as exc:  # noqa: BLE001
        raise AdminTokenUnavailable(AdapterStatus.RETRYABLE_ERROR, "invalid_json") from exc
    token = body.get("access_token") if isinstance(body, dict) else None
    if not isinstance(token, str) or not token:
        raise AdminTokenUnavailable(AdapterStatus.RETRYABLE_ERROR, "access_token_missing")
    try:
        lifetime = float(body.get("expires_in") or _DEFAULT_LIFETIME_SECONDS)
    except (TypeError, ValueError):
        lifetime = _DEFAULT_LIFETIME_SECONDS
    _cache[key] = (token, now + max(lifetime - _EXPIRY_MARGIN_SECONDS, 0.0))
    return token


__all__ = [
    "AdminTokenUnavailable",
    "GRAPHQL_APP_MODE",
    "GRAPHQL_MODES",
    "GRAPHQL_STREAM_BY_MODE",
    "GRAPHQL_TOKEN_MODE",
    "clear_cache",
    "credential_present",
    "is_graphql_mode",
    "orders_api_mode",
    "resolve_admin_token",
]
