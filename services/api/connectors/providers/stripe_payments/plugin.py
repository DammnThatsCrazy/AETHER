"""Stripe charges capability plugin.

Identity: ``stripe.api.charges_read``. Pull-only: a backfill of charges, then
``charge.*`` events for later changes (see ``pull``). Webhooks are not claimed;
the events phase covers updates without an inbound endpoint.

Authentication is a Stripe secret or restricted key. A restricted key needs read
access to Balance, Charges and Events. When it cannot read the Account object,
the connection names its ``stripe_account_id`` and discovery verifies it (Stripe
answers ``Stripe-Account`` requests only for the key's own account).

Readiness is ``sandbox_validated`` (level 4): ``scripts/certify_provider_live.py``
ran these adapters against a Stripe test-mode account and committed the result.
Production stays off until a live-mode record exists.
"""

from __future__ import annotations

from typing import Optional

from shared.certification.readiness import CredentialReadiness
from shared.integration_contracts.capabilities import AccountAdapter, AuthAdapter, PullAdapter
from shared.integration_contracts.identity import ProviderIdentity
from shared.integration_contracts.manifest import (
    Accounts,
    Authentication,
    Availability,
    ConfigFieldSpec,
    Configuration,
    CredentialFieldSpec,
    Deployment,
    EnvironmentAvailability,
    ManifestReadiness,
    ProviderManifest,
    Sync,
    Webhooks,
)
from shared.integration_contracts.normalization import EventNormalizer

from connectors.provider_runtime.plugin import BaseProviderPlugin
from connectors.providers.stripe_payments.account import StripeAccountAdapter
from connectors.providers.stripe_payments.auth import StripeAuthAdapter
from connectors.providers.stripe_payments.normalizer import StripeChargeNormalizer
from connectors.providers.stripe_payments.products import (
    StripeProductNormalizer,
    StripeProductsPullAdapter,
)
from connectors.providers.stripe_payments.pull import StripeChargesPullAdapter


class StripeChargesPlugin(BaseProviderPlugin):
    """Stripe charges (api, charges_read) provider plugin."""

    version = "1.0.0"
    certification_state = "uncertified"

    def identity(self) -> ProviderIdentity:
        return ProviderIdentity(family="stripe", product="api", capability="charges_read")

    def manifest(self) -> ProviderManifest:
        return ProviderManifest(
            provider_family="stripe",
            product_id="api",
            capability_id="charges_read",
            display_name="Stripe Charges",
            category="commerce",
            # Backed by the committed live record in
            # config/provider_live_certification.json (certify_provider fails
            # this claim without a fresh, passing, version-matching record).
            readiness=ManifestReadiness(state=CredentialReadiness.SANDBOX_VALIDATED, level=4),
            availability=Availability(
                tenant_self_service=False,
                environments=EnvironmentAvailability(
                    local=True, integration=True, staging=True, production=False
                ),
            ),
            authentication=Authentication(
                type="api_key",
                credential_schema=[
                    CredentialFieldSpec(name="api_key", type="secret", required=True, secret=True),
                ],
            ),
            configuration=Configuration(
                fields=[
                    ConfigFieldSpec(name="stripe_account_id", type="string", required=False),
                    ConfigFieldSpec(
                        name="source_account_realm",
                        type="enum",
                        required=False,
                        allowed_values=["live", "test"],
                    ),
                ]
            ),
            accounts=Accounts(discovery_supported=True, selection_required=True),
            webhooks=Webhooks(supported=False, registration_supported=False),
            sync=Sync(
                initial_backfill=True,
                incremental=True,
                reconciliation=False,
                cursor="stripe-charges-v1",
            ),
            data_outputs=["bronze.provider_events"],
            product_destinations=[],
            deployment=Deployment(),
        )

    def normalizer(self) -> EventNormalizer:
        return StripeChargeNormalizer()

    def auth(self) -> Optional[AuthAdapter]:
        return StripeAuthAdapter()

    def account(self) -> Optional[AccountAdapter]:
        return StripeAccountAdapter()

    def pull(self) -> Optional[PullAdapter]:
        return StripeChargesPullAdapter(provider_identity=self.identity().key)


class StripeProductsPlugin(StripeChargesPlugin):
    """Stripe products and prices (api, products_read) for the Commerce 360 catalog.

    Same key, account verification and two-phase cursor as charges; a
    restricted key needs Products, Prices and Events read. Each record is a
    product with its prices, normalized to ``commerce.product.updated``.
    """

    version = "1.0.0"

    def identity(self) -> ProviderIdentity:
        return ProviderIdentity(family="stripe", product="api", capability="products_read")

    def manifest(self) -> ProviderManifest:
        base = super().manifest()
        return base.model_copy(
            update={
                "capability_id": "products_read",
                "display_name": "Stripe Products",
                # Backed by its own committed live record.
                "readiness": ManifestReadiness(
                    state=CredentialReadiness.SANDBOX_VALIDATED, level=4
                ),
                "availability": Availability(
                    tenant_self_service=False,
                    environments=EnvironmentAvailability(
                        local=True, integration=True, staging=True, production=False
                    ),
                ),
                "sync": Sync(
                    initial_backfill=True,
                    incremental=True,
                    reconciliation=False,
                    cursor="stripe-products-v1",
                ),
            }
        )

    def normalizer(self) -> EventNormalizer:
        return StripeProductNormalizer()

    def auth(self) -> Optional[AuthAdapter]:
        return StripeAuthAdapter(probe="products")

    def pull(self) -> Optional[PullAdapter]:
        return StripeProductsPullAdapter(provider_identity=self.identity().key)


__all__ = ["StripeChargesPlugin", "StripeProductsPlugin"]
