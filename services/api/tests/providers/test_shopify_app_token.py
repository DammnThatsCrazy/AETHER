"""Shopify ``graphql_app`` profile: Admin tokens minted from the app's client pair."""

from __future__ import annotations

import httpx
import pytest

from shared.credentials.types import ClientSecretCredential
from shared.integration_contracts.acquisition import AcquisitionContext
from shared.integration_contracts.manifest import validate_manifest
from shared.integration_contracts.results import AdapterStatus
from connectors.providers.shopify import app_token
from connectors.providers.shopify.auth import ShopifyAuthAdapter
from connectors.providers.shopify.plugin import ShopifyOrdersPlugin

SHOP = "synthetic-store.myshopify.com"


@pytest.fixture(autouse=True)
def _fresh_cache():
    app_token.clear_cache()
    yield
    app_token.clear_cache()


class _Client:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


CRED = {"client_id": "cid", "client_secret": "csecret"}


@pytest.mark.asyncio
async def test_token_is_minted_once_and_reused_until_near_expiry():
    client = _Client([httpx.Response(200, json={"access_token": "minted", "expires_in": 86399})])
    first = await app_token.resolve_admin_token(client, "graphql_app", SHOP, CRED)
    second = await app_token.resolve_admin_token(client, "graphql_app", SHOP, CRED)
    assert first == second == "minted"
    assert len(client.calls) == 1
    url, kwargs = client.calls[0]
    assert url == f"https://{SHOP}/admin/oauth/access_token"
    assert kwargs["data"]["grant_type"] == "client_credentials"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, AdapterStatus.UNAUTHORIZED),
        (401, AdapterStatus.UNAUTHORIZED),
        (429, AdapterStatus.RATE_LIMITED),
        (503, AdapterStatus.RETRYABLE_ERROR),
    ],
)
async def test_mint_failures_are_classified_without_secrets(status, expected):
    client = _Client([httpx.Response(status, text="csecret echoed")])
    with pytest.raises(app_token.AdminTokenUnavailable) as raised:
        await app_token.resolve_admin_token(client, "graphql_app", SHOP, CRED)
    assert raised.value.status == expected and "csecret" not in raised.value.code


@pytest.mark.asyncio
async def test_token_profile_keeps_the_stored_token():
    client = _Client([])
    token = await app_token.resolve_admin_token(
        client, "graphql", SHOP, {"shop_access_token": "stored"}
    )
    assert token == "stored" and client.calls == []


@pytest.mark.asyncio
async def test_graphql_app_validation_requires_the_client_pair():
    adapter = ShopifyAuthAdapter()
    config = {"orders_api": "graphql_app", "shop_domain": SHOP, "source_account_realm": "test"}
    missing = await adapter.validate_credentials(
        AcquisitionContext(tenant_id="t", provider_identity="shopify.admin.orders_read", config=config)
    )
    assert missing.error_code == "credential_missing_fields"
    assert "client_id" in missing.data["detail"] and "client_secret" in missing.data["detail"]
    ok = await adapter.validate_credentials(
        AcquisitionContext(
            tenant_id="t",
            provider_identity="shopify.admin.orders_read",
            config=config,
            credential=ClientSecretCredential(client_id="cid", client_secret="csecret"),
        )
    )
    assert ok.success


def test_manifest_declares_the_client_credentials_profile_and_its_stream():
    manifest = validate_manifest(ShopifyOrdersPlugin().manifest())
    profiles = {p.name: p for p in manifest.authentication.credential_profiles}
    app = profiles["graphql_app_client_credentials"]
    assert (app.mode_value, app.required_fields) == ("graphql_app", ["client_id", "client_secret"])
    streams = {s.stream_id: s for s in manifest.streams}
    assert streams["orders_app"].activation_config_value == "graphql_app"
    assert streams["orders_app"].cursor_scheme == streams["orders"].cursor_scheme
