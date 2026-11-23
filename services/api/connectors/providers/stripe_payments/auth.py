"""Stripe credential validation and live connection test (:class:`AuthAdapter`).

``validate_credentials`` is structural: a well-formed ``sk_``/``rk_`` key whose
realm matches the configured ``source_account_realm`` when one is set. ``test``
reads ``/v1/balance`` (available to secret keys and any restricted key with
balance read) and then the first page of the capability's own stream (charges
or products), so a passing test proves the key authenticates and can read what
the capability pulls.
"""

from __future__ import annotations

import time
from typing import Any

from shared.integration_contracts.acquisition import AcquisitionContext
from shared.integration_contracts.results import AdapterResult, AdapterStatus

from connectors.providers.stripe_payments import client as _transport
from connectors.providers.stripe_payments.client import (
    StripeFailure,
    api_key,
    get,
    key_realm,
)


def _structural_failure(context: AcquisitionContext) -> AdapterResult[Any] | None:
    key = api_key(context)
    if not key:
        return AdapterResult(
            success=False,
            status=AdapterStatus.PERMANENT_ERROR,
            error_code="credential_missing_fields",
            retryable=False,
            data={"detail": "missing credential fields: api_key"},
        )
    realm = key_realm(key)
    if realm is None:
        return AdapterResult(
            success=False,
            status=AdapterStatus.PERMANENT_ERROR,
            error_code="api_key_malformed",
            retryable=False,
            data={"detail": "api_key must be a Stripe secret (sk_) or restricted (rk_) key"},
        )
    configured = context.config.get("source_account_realm")
    if configured and configured != realm:
        return AdapterResult(
            success=False,
            status=AdapterStatus.PERMANENT_ERROR,
            error_code="source_account_realm_mismatch",
            retryable=False,
            data={"detail": f"the key reads {realm} data but the connection is set to {configured}"},
        )
    return None


class StripeAuthAdapter:
    """``probe`` is the list endpoint the capability pulls; the test reads its
    first page so a pass proves the key can read that stream."""

    def __init__(self, probe: str = "charges") -> None:
        self._probe = probe

    async def validate_credentials(self, context: AcquisitionContext) -> AdapterResult[Any]:
        return _structural_failure(context) or AdapterResult.ok({})

    async def test(self, context: AcquisitionContext) -> AdapterResult[Any]:
        failure = _structural_failure(context)
        if failure is not None:
            return failure
        key = api_key(context)
        start = time.perf_counter()
        try:
            async with _transport.http_client() as client:
                balance = await get(client, key, "balance")
                await get(client, key, self._probe, {"limit": 1})
        except StripeFailure as exc:
            return exc.result((time.perf_counter() - start) * 1000.0)
        livemode = bool(balance.get("livemode"))
        return AdapterResult.ok(
            {
                "detail": f"Stripe reachable; {self._probe} readable",
                "status": "ok",
                "source_account_realm": "live" if livemode else "test",
            },
            latency_ms=(time.perf_counter() - start) * 1000.0,
        )


__all__ = ["StripeAuthAdapter"]
