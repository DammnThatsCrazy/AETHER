"""Stripe account discovery and selection (:class:`AccountAdapter`).

A key belongs to exactly one Stripe account. Discovery resolves and verifies it
(see :func:`resolve_account <connectors.providers.stripe_payments.client.resolve_account>`)
and returns one account keyed ``stripe:{acct_id}``. Without a credential,
discovery can still return the configured account structurally, but marks it
unverified; pulls require the verified id.
"""

from __future__ import annotations

from typing import Any

from shared.integration_contracts.acquisition import AcquisitionContext, ProviderAccount
from shared.integration_contracts.results import AdapterResult, AdapterStatus

from connectors.providers.stripe_payments import client as _transport
from connectors.providers.stripe_payments.client import (
    StripeFailure,
    api_key,
    configured_account_id,
    key_realm,
    resolve_account,
)


def _account(account_id: str, realm: str | None, *, verified: bool) -> ProviderAccount:
    return ProviderAccount(
        account_id=f"stripe:{account_id}",
        display_name=account_id,
        external_id=account_id if verified else None,
        metadata={
            "stripe_account_id": account_id,
            "source_account_realm": realm,
            "verified": verified,
        },
    )


class StripeAccountAdapter:
    async def discover_accounts(
        self, context: AcquisitionContext
    ) -> AdapterResult[list[ProviderAccount]]:
        configured = configured_account_id(context)
        key = api_key(context)
        if not key:
            if configured is None:
                return AdapterResult(
                    success=False,
                    status=AdapterStatus.PERMANENT_ERROR,
                    error_code="stripe_account_id_required",
                    retryable=False,
                    data={"detail": "a credential or stripe_account_id is required"},
                )
            return AdapterResult.ok([_account(configured, None, verified=False)])
        realm = key_realm(key)
        if realm is None:
            return AdapterResult(
                success=False,
                status=AdapterStatus.PERMANENT_ERROR,
                error_code="api_key_malformed",
                retryable=False,
            )
        try:
            async with _transport.http_client() as client:
                account_id = await resolve_account(client, key, configured)
        except StripeFailure as exc:
            return exc.result()
        return AdapterResult.ok([_account(account_id, realm, verified=True)])

    async def select_account(
        self, context: AcquisitionContext, *, account_id: str
    ) -> AdapterResult[Any]:
        discovered = await self.discover_accounts(context)
        if not discovered.success:
            return discovered
        accounts = discovered.data or []
        if any(account.account_id == account_id for account in accounts):
            return AdapterResult.ok({"account_id": account_id})
        return AdapterResult(
            success=False,
            status=AdapterStatus.PERMANENT_ERROR,
            error_code="account_mismatch",
            retryable=False,
            data={"detail": "the selected account is not the key's Stripe account"},
        )


__all__ = ["StripeAccountAdapter"]
