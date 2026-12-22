"""Shopify products for the catalog: synthetic transport tests (no live credentials)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from shared.integration_contracts.acquisition import AcquisitionContext
from shared.integration_contracts.events import make_raw_record
from shared.integration_contracts.manifest import validate_manifest
from shared.integration_contracts.results import AdapterStatus
from connectors.providers.shopify import app_token
from connectors.providers.shopify import graphql_pull as gql
from connectors.providers.shopify.plugin import ShopifyProductsPlugin
from connectors.providers.shopify.products import ShopifyProductNormalizer

SHOP = "synthetic-store.myshopify.com"
SHOP_GID = "gid://shopify/Shop/42"


@pytest.fixture(autouse=True)
def _cache():
    app_token.clear_cache()
    yield
    app_token.clear_cache()


def _ctx(**config):
    base = {"admin_api": "graphql", "shop_domain": SHOP, "source_account_realm": "test",
            "_verified_shop_gid": SHOP_GID}
    base.update(config)
    return AcquisitionContext.model_construct(
        tenant_id="t1", provider_identity="shopify.admin.products_read", connection_id="c1",
        account_id=f"shop:{SHOP}", stream_id="products", config=base,
        credential={"shop_access_token": "tok"},
    )


def _node(pid="101", updated="2026-11-20T00:00:00Z", status="ACTIVE"):
    return {"id": f"gid://shopify/Product/{pid}", "legacyResourceId": pid, "title": "Board",
            "descriptionHtml": "<p>x</p>", "status": status, "updatedAt": updated,
            "createdAt": updated, "vendor": "V", "productType": "T", "handle": "board",
            "variants": {"nodes": [{"id": "gid://shopify/ProductVariant/9", "legacyResourceId": "9",
                                    "title": "Default Title", "sku": "SKU", "price": "19.95",
                                    "availableForSale": True}]}}


def _install(monkeypatch, handler):
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(gql, "_http_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(wrapped)))
    return seen


def _gql_body(request):
    return json.loads(request.content)


@pytest.mark.asyncio
async def test_connection_test_requires_the_read_products_scope(monkeypatch):
    scopes = [{"handle": "read_orders"}]

    def handler(request):
        return httpx.Response(200, json={"data": {
            "shop": {"id": SHOP_GID, "name": "S", "currencyCode": "USD"},
            "currentAppInstallation": {"accessScopes": scopes}}})

    _install(monkeypatch, handler)
    plugin = ShopifyProductsPlugin()
    denied = await plugin.auth().test(_ctx())
    assert denied.error_code == "read_products_required"
    scopes.append({"handle": "read_products"})
    assert (await plugin.auth().test(_ctx())).success
    account = (await plugin.account().discover_accounts(_ctx())).data[0]
    assert (account.account_id, account.external_id, account.currency) == (f"shop:{SHOP}", SHOP_GID, "USD")


@pytest.mark.asyncio
async def test_graphql_app_mints_a_token_from_the_client_pair(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/admin/oauth/access_token":
            return httpx.Response(200, json={"access_token": "minted", "expires_in": 3600})
        assert request.headers["X-Shopify-Access-Token"] == "minted"
        return httpx.Response(200, json={"data": {
            "shop": {"id": SHOP_GID, "name": "S", "currencyCode": "USD"},
            "currentAppInstallation": {"accessScopes": [{"handle": "read_products"}]}}})

    monkeypatch.setattr(gql, "_http_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    ctx = _ctx(admin_api="graphql_app")
    object.__setattr__(ctx, "credential", {"client_id": "cid", "client_secret": "csec"})
    assert (await ShopifyProductsPlugin().auth().test(ctx)).success
    assert seen[0].url.path == "/admin/oauth/access_token"


@pytest.mark.asyncio
async def test_pull_pages_by_updated_at_and_resumes_from_the_newest_seen(monkeypatch):
    calls = []

    def handler(request):
        variables = _gql_body(request)["variables"]
        calls.append(variables)
        if variables["after"] is None and variables["search"] is None:
            return httpx.Response(200, json={"data": {"shop": {"currencyCode": "USD"}, "products": {
                "pageInfo": {"hasNextPage": True, "endCursor": "c1"}, "nodes": [_node("1", "2026-11-20T00:00:00Z")]}}})
        return httpx.Response(200, json={"data": {"shop": {"currencyCode": "USD"}, "products": {
            "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [_node("2", "2026-11-21T00:00:00Z")]}}})

    _install(monkeypatch, handler)
    pull = ShopifyProductsPlugin().pull()
    first = (await pull.fetch(_ctx(), cursor=None)).data
    assert first.has_more and first.records[0].payload["shop_currency"] == "USD"
    assert first.records[0].source_account_key == SHOP_GID
    second = (await pull.fetch(_ctx(), cursor=first.next_cursor)).data
    assert second.has_more is False
    state = json.loads(base64.urlsafe_b64decode(second.next_cursor))
    assert state["lower"] == "2026-11-21T00:00:00Z" and state["after"] is None
    await pull.fetch(_ctx(), cursor=second.next_cursor)
    assert calls[-1]["search"] == "updated_at:>='2026-11-21T00:00:00Z'"


@pytest.mark.asyncio
async def test_pull_refuses_an_unverified_shop_and_another_connections_cursor(monkeypatch):
    _install(monkeypatch, lambda r: httpx.Response(500))
    pull = ShopifyProductsPlugin().pull()
    assert (await pull.fetch(_ctx(_verified_shop_gid=None), cursor=None)).error_code == "selected_shop_unverified"
    foreign = base64.urlsafe_b64encode(json.dumps({"v": 1, "stream": "products", "connection": "other",
                                                   "shop": SHOP}).encode()).decode()
    assert (await pull.fetch(_ctx(), cursor=foreign)).error_code == "cursor_invalid"
    assert (await pull.fetch(_ctx(admin_api="rest"), cursor=None)).error_code == "admin_api_invalid"


def _raw(node, currency="USD"):
    return make_raw_record(provider_identity="shopify.admin.products_read",
                           provider_record_id=node["legacyResourceId"], provider_record_type="product",
                           payload={"product": node, "shop_currency": currency}, tenant_id="t1",
                           account_id=f"shop:{SHOP}", provider_occurred_at=node["updatedAt"])


def test_normalizer_keys_products_and_variants_by_numeric_id():
    event = ShopifyProductNormalizer().normalize(_raw(_node())).events[0]
    assert event.event_type == "commerce.product.updated" and event.provider == "shopify"
    data = event.data
    assert (data["product_id"], data["status"]) == ("101", "active")
    assert data["variants"] == [{"variant_id": "9", "title": "Board", "sku": "SKU", "price": "19.95",
                                 "currency": "USD", "available": True}]
    archived = ShopifyProductNormalizer().normalize(_raw(_node(status="ARCHIVED"))).events[0]
    assert archived.data["status"] == "archived"


def test_manifest_declares_both_graphql_profiles_honestly():
    manifest = validate_manifest(ShopifyProductsPlugin().manifest())
    assert {p.mode_value: p.required_fields for p in manifest.authentication.credential_profiles} == {
        "graphql": ["shop_access_token"], "graphql_app": ["client_id", "client_secret"]}
    assert manifest.webhooks.supported is False


async def test_a_product_with_more_than_one_page_of_variants_is_persisted_whole(monkeypatch):
    # Shopify returns 100 variants per page; a bigger product must not be
    # stored as a complete snapshot missing its other offers.
    def variant(n):
        return {"id": f"gid://shopify/ProductVariant/{n}", "legacyResourceId": str(n), "title": f"V{n}",
                "sku": f"S{n}", "price": "1.00", "availableForSale": True}

    big = _node("7")
    big["variants"] = {"pageInfo": {"hasNextPage": True, "endCursor": "v1"},
                       "nodes": [variant(n) for n in range(100)]}
    requested = []

    def handler(request):
        body = _gql_body(request)
        if "AetherProductVariants" in body["query"]:
            requested.append(body["variables"])
            return httpx.Response(200, json={"data": {"product": {"variants": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [variant(n) for n in range(100, 130)]}}}})
        return httpx.Response(200, json={"data": {"shop": {"currencyCode": "USD"}, "products": {
            "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [big]}}})

    _install(monkeypatch, handler)
    record = (await ShopifyProductsPlugin().pull().fetch(_ctx(), cursor=None)).data.records[0]
    assert requested == [{"id": "gid://shopify/Product/7", "after": "v1"}]
    variants = record.payload["product"]["variants"]
    assert len(variants["nodes"]) == 130 and "pageInfo" not in variants
    assert "variants_incomplete" not in record.payload["product"]
